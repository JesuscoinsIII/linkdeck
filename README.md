# LinkDeck

One web page for the tools that tie a Linux desktop to an Android phone.

LinkDeck started as a pile of shell scripts for getting an Ubuntu (GNOME/Wayland) PC and a
GrapheneOS Pixel to work together: share files, use each other's cameras, microphones and
screens, and run things on the PC from the phone. This repo puts them behind one small web
app that you open from the phone (or anywhere on your private network).

It should work with any Android phone and most Linux desktops. It is developed on
Ubuntu + GrapheneOS, so that is the best-tested pair.

## Tools

| Tool | What it does | Uses |
|---|---|---|
| 🖥️ **System** | Health of the PC: load, memory, disk, services, whether the phone is reachable over KDE Connect / Tailscale / Bluetooth, recent errors | `systemctl`, `tailscale`, `kdeconnect-cli`, `bluetoothctl` |
| 📁 **Files** | Browse, search, upload to and download from a shared folder; push a file to the phone | `kdeconnect-cli` |
| 🔄 **Syncthing** | Which devices have a copy of each synced folder, what is stuck, disk use: shows [Observatory for Syncthing](https://github.com/dergigi/syncthing-observatory) behind LinkDeck's sign-in, read-only | `syncthing-observatory` (installed separately) |
| 🎬 **Studio** | Take photos / record video and audio with the camera of whatever device has the page open; tagged, searchable media library | browser only |
| 📷 **Camera** | Photos and recordings from the PC webcam, the phone's front and back cameras, the PC screen and the phone screen | `ffmpeg`, `scrcpy`, `adb` |
| 📱 **Phone** | Phone sound through the PC speakers, PC sound on the phone, two-way talk, phone mic on the PC, mirror the phone screen, PC screen on the phone (RDP), ring the phone, send it text, links and the clipboard | `bluetoothctl`, `pactl`, `scrcpy`, `adb`, `kdeconnect-cli` |
| 📡 **Mesh** | Message people nearby over Bluetooth with no internet: the PC becomes a node on the open [bitchat](https://bitchat.free) mesh, so it talks to the bitchat apps for Android and iPhone and relays for them. Public chat and end-to-end encrypted private messages. Off until you switch it on | BlueZ, `python3-gi`, `python3-cryptography` |
| 🧬 **DNA** | Read a raw DNA file from 23andMe or AncestryDNA (ancestry estimate, traits, polygenic scores, notable variants) or a FASTA/FASTQ sequence (base counts, reading frames, proteins): shows the web pages of [DNAnalyzer](https://github.com/VerisimilitudeX/DNAnalyzer) behind LinkDeck's sign-in. The file is read in the browser and never uploaded; trackers and outside scripts are blocked | a copy of DNAnalyzer (`python3 -m linkdeck dna-install`; needs `git`, `curl`) |
| 🗝️ **Gene Keys** | Work out [Gene Keys](https://genekeys.com) profiles from birth date, time and time zone, and see on a map which keys you and other people share or complete, with suggestions for what two people could do and build together. Birth details stay in one file on the PC | nothing extra (the astronomy is bundled); optional `claude` for written ideas |
| 🎙️ **Claude** | Type or dictate a request and [Claude Code](https://claude.com/claude-code) carries it out on the PC; health summary; start a remote-control session | `claude`, optional `faster-whisper` |

Every tool is optional. The home page tells you which programs a tool is missing.

## Quick start

```bash
git clone https://github.com/JesuscoinsIII/linkdeck.git
cd linkdeck
pip install -e .            # or: sudo apt install python3-flask   (Flask is the only dependency)
                            # Mesh tool as well: pip install -e ".[mesh]", or python3-cryptography + python3-gi

mkdir -p ~/.config/linkdeck
cp linkdeck.env.example ~/.config/linkdeck/linkdeck.env   # then fill in your phone's details

python3 -m linkdeck          # http://127.0.0.1:8800
python3 -m linkdeck password # the login password (generated on first run)
```

Programs the tools call, install what you want to use:

```bash
sudo apt install kdeconnect ffmpeg scrcpy adb pulseaudio-utils pipewire-bin bluez libnotify-bin
```

### Settings

Everything lives in `~/.config/linkdeck/linkdeck.env`, a plain `KEY=value` file that the web
app, the helper scripts and systemd all read. [`linkdeck.env.example`](linkdeck.env.example)
explains each value and the command that finds it. `python3 -m linkdeck config` shows what is in effect.

### Reaching it from the phone

LinkDeck listens on `127.0.0.1` by default. The recommended way to reach it from the phone is
[Tailscale](https://tailscale.com), which also gives you https (browsers only allow camera and
microphone on https pages):

```bash
tailscale serve --bg --https=8443 http://127.0.0.1:8800
# then open https://<your-pc>.<your-tailnet>.ts.net:8443/ on the phone
```

Set `LINKDECK_OWNER` to your Tailscale login and you are let in without the password when you
come through `tailscale serve`.

### Run at login

```bash
cp systemd/linkdeck.service ~/.config/systemd/user/   # edit WorkingDirectory if needed
systemctl --user daemon-reload && systemctl --user enable --now linkdeck
```

### Phone set-up (once)

- **KDE Connect**: install it on the phone, pair with the PC.
- **Bluetooth audio**: pair the phone with the PC, or use *Phone → Re-pair*.
- **Wireless debugging** (phone cameras, mic, screen): enable Developer options → Wireless
  debugging, then `adb pair <ip>:<port>` once. LinkDeck finds the changing port by itself afterwards.
- **Dictation**: `pip install faster-whisper numpy` (in a virtualenv is fine: point
  `LINKDECK_VOICE_PYTHON` at its `python`).

The helper scripts in [`linkdeck/scripts`](linkdeck/scripts) also work on their own from a terminal
or as KDE Connect "run commands", e.g. `linkdeck/scripts/cam photo phone-back`.

## Security

LinkDeck can read your files, use your cameras and microphones, and (with the Claude tool) run
commands on your computer. Treat it like SSH access.

- Keep it on `127.0.0.1` or a private network such as a tailnet. **Never expose it to the internet.**
- Every page needs the password or the Tailscale owner login; POSTs from other web sites are refused.
- Files only ever shows the shared folder, never overwrites on upload and has no delete.
- The Claude tool runs with `LINKDECK_CLAUDE_MODE`; `default` refuses anything that needs a
  permission prompt. Raise it only if you understand what that allows.

Found a hole? See [SECURITY.md](SECURITY.md).

## Contributing

New tools and fixes are very welcome: a tool is one Python file and one template.
See [CONTRIBUTING.md](CONTRIBUTING.md) and the [roadmap](ROADMAP.md).

```bash
python3 -m unittest discover -s tests -v
```

## License

[MIT](LICENSE)
