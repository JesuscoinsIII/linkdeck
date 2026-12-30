# Desktop buttons

Launchers for the computer's app grid or desktop. Copy one, set the path to your checkout, and
make it launchable:

```bash
sed "s|@LINKDECK@|$PWD|" desktop/sound-to-phone.desktop > ~/.local/share/applications/linkdeck-sound-to-phone.desktop
# optional icon on the desktop (GNOME):
cp ~/.local/share/applications/linkdeck-sound-to-phone.desktop ~/Desktop/
chmod +x ~/Desktop/linkdeck-sound-to-phone.desktop
gio set ~/Desktop/linkdeck-sound-to-phone.desktop metadata::trusted true
```
