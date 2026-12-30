"""A bitchat-compatible Bluetooth mesh node.

bitchat (https://github.com/permissionlesstech/bitchat, public domain) is an open protocol
for messaging over Bluetooth Low Energy without internet: every device relays for the
others. This package speaks that protocol so LinkDeck can talk to the bitchat phone apps.

  protocol.py   the packets on the wire (no Bluetooth, no keys)
  noise.py      end-to-end encryption for private messages (Noise XX)
  node.py       the mesh node: peers, relaying, public and private messages
  ble.py        the Bluetooth link, through BlueZ (Linux only; imported on demand)

Only ble.py touches hardware. Everything else runs, and is tested, without a radio.
"""
