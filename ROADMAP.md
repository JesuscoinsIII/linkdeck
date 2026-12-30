# Roadmap

Ideas, roughly in order. Open an issue to claim one or suggest another.

## Next
- Settings page: edit `linkdeck.env` and find the phone's ids from the browser.
- Live status on the home page (recording in progress, phone audio on, Claude busy).
- Clipboard tool: paste text from phone to PC and back.
- Notifications tool: recent phone notifications, reply from the PC (KDE Connect).
- Installable as a phone home-screen app (web manifest, icon).

- Mesh: tested so far against bitchat's published test vectors and between LinkDeck nodes; reports from
  real bitchat phones wanted. Then: read receipts, favourites, sending files, answering history sync requests.

## Later
- Battery / connectivity of the phone, with history.
- Syncthing: conflicts list, pause/resume (the read-only view is done, via Observatory).
- Files: rename, move and delete with confirmation and a trash folder; zip download of folders.
- Camera: live preview of phone cameras in the page; choose resolution.
- DNA: open a file straight from the shared folder; icons and fonts kept locally like Chart.js; the DNAnalyzer
  Java server for the command-line profiles (the in-browser pages are done).
- Gene Keys: checks against published profiles wanted; edit a person; groups of three or more; a link a
  friend can open to add their own birth details.
- Several phones.
- Other desktops: KDE Plasma screen recording, X11.
- Packaging: `pipx install`, a .deb.
- Translations.

## Testing wanted
- Mesh with bitchat on Android and iPhone; Bluetooth adapters other than Intel.
- Phones other than Pixel / GrapheneOS, Android versions before 14.
- Fedora, Arch, Debian; KDE Plasma and other desktops.
