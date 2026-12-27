# Sourced by the helper scripts: loads the LinkDeck settings.
# Values already in the environment win over the settings file.
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
_conf="${LINKDECK_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/linkdeck/linkdeck.env}"
if [ -r "$_conf" ]; then
    _saved="$(export -p | grep -E '^declare -x LINKDECK_')"
    set -a; . "$_conf"; set +a
    eval "$_saved"
fi
unset _conf _saved

SHARED="${LINKDECK_SHARED:-$HOME/Shared}"
KDE_ID="${LINKDECK_KDE_ID:-}"
PHONE_IP="${LINKDECK_PHONE_IP:-}"
PHONE_NAME="${LINKDECK_PHONE_NAME:-Phone}"
BT_MAC="${LINKDECK_BT_MAC:-}"

# Services started by systemd or KDE Connect get a minimal environment.
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"

# True when the result should also be pushed to the phone and the desktop:
# the script was not started from a terminal (e.g. a KDE Connect "run command")
# and not from the web page (which shows the result itself).
notify_wanted() { [ ! -t 1 ] && [ "${LINKDECK_NOTIFY:-1}" != 0 ] && [ -z "$QUIET" ]; }

# say TEXT: print it, and notify when wanted. APP_NAME / APP_ICON set by each script.
say() {
    echo "$1"
    if notify_wanted; then
        [ -n "$KDE_ID" ] && kdeconnect-cli -d "$KDE_ID" --ping-msg "$1" >/dev/null 2>&1
        notify-send -a "${APP_NAME:-LinkDeck}" -i "${APP_ICON:-phone}" "${APP_NAME:-LinkDeck}" "$1" >/dev/null 2>&1
    fi
}

# Short sound on the computer so a command sent from the phone is audible.
chime() { ( pw-play "/usr/share/sounds/freedesktop/stereo/$1.oga" >/dev/null 2>&1 & ) ; }

need() {   # need VALUE NAME: stop with a clear message when a setting is missing
    [ -n "$1" ] || { say "Set $2 in ~/.config/linkdeck/linkdeck.env first."; exit 2; }
}
