"""The mesh node: who is around, what was said, and what to pass on.

It knows nothing about Bluetooth. A transport hands it every frame it hears
(`receive(frame, link)`) and tells it when links come and go; the node calls
`transport.send(frame, to=None, exclude=None)` to speak. A link is any hashable value the
transport uses for one neighbouring device. That keeps this file testable with two nodes
wired back to back (tests/test_mesh.py).

What it does:
  * announces itself (nickname + public keys, signed) and learns others the same way;
  * public messages: signed, shown only if the signature matches the announced key;
  * private messages: Noise XX session per peer, delivery receipts;
  * relays every packet that is not for itself, with the TTL lowered, once.
"""
import hashlib
import json
import os
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.serialization import (Encoding, NoEncryption, PrivateFormat,
                                                          PublicFormat)

from . import noise
from . import protocol as P

ANNOUNCE_EVERY = 30              # seconds
PEER_TIMEOUT = 180               # no announce for this long: shown as gone
CLOCK_SKEW = 600                 # announces further off than this are ignored
HANDSHAKE_TIMEOUT = 15
HANDSHAKE_TRIES = 3
FRAGMENT_TIMEOUT = 30
MAX_FRAGMENT_SETS = 32
MAX_FRAGMENTS = 256
MAX_SEEN = 5000
MAX_MESSAGES = 500
MAX_PEERS = 500
MAX_PENDING = 20
PUBLIC_TEXT_BYTES = 2000
PRIVATE_TEXT_BYTES = 255         # what every bitchat client can read


class Identity:
    """The node's two long-term keys: X25519 for private messages, Ed25519 for signatures."""

    def __init__(self, noise_key=None, signing_key=None):
        self.noise_key = noise_key or X25519PrivateKey.generate()
        self.signing_key = signing_key or Ed25519PrivateKey.generate()
        self.noise_public = noise.public_bytes(self.noise_key)
        self.signing_public = self.signing_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.id = P.peer_id(self.noise_public)

    @property
    def fingerprint(self):
        """What two people compare to be sure of each other: SHA-256 of the encryption key."""
        return hashlib.sha256(self.noise_public).hexdigest()

    @classmethod
    def load(cls, path):
        """Read the keys from `path`, creating them (readable by the owner only) the first time."""
        try:
            with open(path) as f:
                saved = json.load(f)
            return cls(X25519PrivateKey.from_private_bytes(bytes.fromhex(saved["noise"])),
                       Ed25519PrivateKey.from_private_bytes(bytes.fromhex(saved["signing"])))
        except FileNotFoundError:
            pass
        me = cls()
        raw = lambda key: key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()).hex()  # noqa: E731
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"noise": raw(me.noise_key), "signing": raw(me.signing_key)}, f)
        return me


@dataclass
class Peer:
    id: bytes
    nickname: str = ""
    noise_public: bytes | None = None
    signing_public: bytes | None = None
    last_seen: float = 0
    link: object = None          # set while the peer is a direct neighbour
    session: object = None       # noise.Session once a private channel exists
    handshake: object = None
    handshake_at: float = 0
    tries: int = 0
    pending: list = field(default_factory=list)      # private payloads waiting for the session

    @property
    def name(self):
        return self.nickname or "anon" + self.id.hex()[:4]


class NullTransport:
    def send(self, frame, to=None, exclude=None):
        pass

    def frame_limit(self):
        return P.MAX_FRAME


class Node:
    def __init__(self, identity, nickname="", transport=None, clock=time.time):
        self.me = identity
        self.nickname = (nickname or "anon" + identity.id.hex()[:4])[:40]
        self.transport = transport or NullTransport()
        self.clock = clock
        self.lock = threading.RLock()
        self.peers = OrderedDict()               # id -> Peer
        self.messages = []                       # dicts, oldest first; see _add_message
        self.seq = 0
        self._seen = OrderedDict()               # packets already handled
        self._fragments = OrderedDict()          # (sender, id) -> {"at", "total", "type", "parts"}
        self._last_announce = 0

    # --- what the page shows ---------------------------------------------------------------

    def snapshot(self, since=0):
        with self.lock:
            now = self.clock()
            talked = {m["peer"] for m in self.messages if m["peer"]}
            peers = [{"id": p.id.hex(), "nick": p.name, "online": now - p.last_seen < PEER_TIMEOUT,
                      "direct": p.link is not None, "secure": p.session is not None}
                     for p in self.peers.values()
                     if now - p.last_seen < PEER_TIMEOUT or p.id.hex() in talked]
            peers.sort(key=lambda p: (not p["online"], p["nick"].lower()))
            return {"me": {"id": self.me.id.hex(), "nick": self.nickname, "fingerprint": self.me.fingerprint},
                    "peers": peers, "seq": self.seq,
                    "messages": [m for m in self.messages if m["seq"] > since]}

    def _add_message(self, **m):
        self.seq += 1
        m["seq"] = m["uid"] = self.seq           # uid stays; seq moves when the message changes
        self.messages.append(m)
        del self.messages[:-MAX_MESSAGES]
        return m

    def _touch(self, m):
        """A message changed (delivered, failed): give it a new seq so pages fetch it again."""
        self.seq += 1
        m["seq"] = self.seq

    # --- sending ---------------------------------------------------------------------------

    def _packet(self, ptype, payload, recipient=None):
        p = P.Packet(ptype, self.me.id, payload, recipient, int(self.clock() * 1000))
        for data in P.signing_inputs(p)[:1]:
            p.signature = self.me.signing_key.sign(data)
        return p

    def _send(self, packet, to=None, exclude=None):
        limit = max(128, min(P.MAX_FRAME, self.transport.frame_limit()))
        for piece in P.fragment(packet, os.urandom(8), limit):
            frame = P.encode(piece)
            if frame is None:
                return
            if len(frame) > limit:
                frame = P.encode(piece, padding=False)
            self.transport.send(frame, to=to, exclude=exclude)

    def _send_to_peer(self, peer, ptype, payload):
        # Straight to a direct neighbour; otherwise to everyone, and the mesh carries it.
        self._send(self._packet(ptype, payload, peer.id), to=peer.link)

    def announce(self):
        with self.lock:
            self._last_announce = self.clock()
            neighbours = [p.id for p in self.peers.values() if p.link is not None]
            payload = P.encode_announce(self.nickname, self.me.noise_public, self.me.signing_public, neighbours)
            self._send(self._packet(P.ANNOUNCE, payload))

    def leave(self):
        with self.lock:
            self._send(self._packet(P.LEAVE, b""))

    def send_public(self, text):
        text = text.strip()
        if not text:
            return False, "Nothing to send."
        if len(text.encode()) > PUBLIC_TEXT_BYTES:
            return False, "Too long: keep public messages under %d bytes." % PUBLIC_TEXT_BYTES
        with self.lock:
            self._send(self._packet(P.MESSAGE, text.encode(), P.BROADCAST))
            self._add_message(kind="public", peer="", sender=self.me.id.hex(), nick=self.nickname,
                              text=text, ts=self.clock(), mine=True, state="sent", id="")
        return True, "Sent."

    def send_private(self, peer_hex, text):
        text = text.strip()
        if not text:
            return False, "Nothing to send."
        if len(text.encode()) > PRIVATE_TEXT_BYTES:
            return False, "Too long: private messages hold %d bytes." % PRIVATE_TEXT_BYTES
        with self.lock:
            try:
                peer = self.peers.get(bytes.fromhex(peer_hex))
            except ValueError:
                peer = None
            if not peer:
                return False, "That person is not on the mesh."
            message_id = str(uuid.uuid4())
            m = self._add_message(kind="private", peer=peer.id.hex(), sender=self.me.id.hex(),
                                  nick=self.nickname, text=text, ts=self.clock(), mine=True,
                                  state="sending", id=message_id)
            payload = P.encode_private_message(message_id, text)
            if peer.session:
                self._send_to_peer(peer, P.NOISE_ENCRYPTED, peer.session.encrypt(payload))
                m["state"] = "sent"
                return True, "Sent."
            if len(peer.pending) >= MAX_PENDING:
                m["state"] = "failed"
                return False, "Too many messages are waiting for a secure channel with %s." % peer.name
            peer.pending.append((message_id, payload))
            if not peer.handshake:
                peer.tries = 0
                self._start_handshake(peer)
        return True, "Setting up a secure channel, then sending."

    # --- periodic work ---------------------------------------------------------------------

    def tick(self):
        """Call every few seconds."""
        with self.lock:
            now = self.clock()
            if now - self._last_announce >= ANNOUNCE_EVERY:
                self.announce()
            for peer in self.peers.values():
                if peer.handshake and now - peer.handshake_at > HANDSHAKE_TIMEOUT:
                    peer.handshake = None
                    if peer.pending and peer.tries < HANDSHAKE_TRIES:
                        self._start_handshake(peer)
                    elif peer.pending:
                        self._fail_pending(peer)
            for key in [k for k, f in self._fragments.items() if now - f["at"] > FRAGMENT_TIMEOUT]:
                del self._fragments[key]

    def _fail_pending(self, peer):
        waiting = {message_id for message_id, _payload in peer.pending}
        peer.pending.clear()
        for m in self.messages:
            if m["mine"] and m["id"] in waiting:
                m["state"] = "failed"
                self._touch(m)

    # --- links -----------------------------------------------------------------------------

    def link_up(self, link):
        """A neighbour connected: introduce ourselves."""
        self.announce()

    def link_down(self, link):
        with self.lock:
            for peer in self.peers.values():
                if peer.link == link:
                    peer.link = None

    # --- receiving -------------------------------------------------------------------------

    def receive(self, frame, link=None):
        packet = P.decode(frame)
        if packet is None or packet.sender == self.me.id:
            return
        with self.lock:
            if self._already_seen(packet):
                return
            self._handle(packet, link)
            # Pass it on unless it was for us alone. Patching the TTL in the frame as received
            # keeps the signed bytes exactly as the sender made them.
            if packet.recipient != self.me.id and packet.ttl > 1:
                self.transport.send(P.with_ttl(bytes(frame), packet.ttl - 1), exclude=link)

    def _already_seen(self, packet):
        key = hashlib.sha256(bytes([packet.type]) + packet.sender + (packet.recipient or b"")
                             + packet.timestamp.to_bytes(8, "big") + packet.payload).digest()[:16]
        if key in self._seen:
            return True
        self._seen[key] = True
        if len(self._seen) > MAX_SEEN:
            self._seen.popitem(last=False)
        return False

    def _handle(self, packet, link):
        mine = packet.recipient == self.me.id
        if packet.type == P.ANNOUNCE:
            self._on_announce(packet, link)
        elif packet.type == P.MESSAGE and packet.is_broadcast:
            self._on_public(packet)
        elif packet.type == P.LEAVE:
            peer = self.peers.get(packet.sender)
            if peer and self._signed_by(packet, peer):
                peer.last_seen, peer.link = 0, None
        elif packet.type == P.NOISE_HANDSHAKE and mine:
            self._on_handshake(packet)
        elif packet.type == P.NOISE_ENCRYPTED and mine:
            self._on_encrypted(packet)
        elif packet.type == P.FRAGMENT and (mine or packet.is_broadcast):
            self._on_fragment(packet, link)

    def _signed_by(self, packet, peer):
        if not packet.signature or not peer.signing_public:
            return False
        key = Ed25519PublicKey.from_public_bytes(peer.signing_public)
        for data in P.signing_inputs(packet):
            try:
                key.verify(packet.signature, data)
                return True
            except InvalidSignature:
                pass
        return False

    def _peer(self, peer_id):
        peer = self.peers.get(peer_id)
        if not peer:
            if len(self.peers) >= MAX_PEERS:     # forget whoever was heard from longest ago
                oldest = min(self.peers.values(), key=lambda p: p.last_seen)
                del self.peers[oldest.id]
            peer = self.peers[peer_id] = Peer(peer_id)
        return peer

    def _on_announce(self, packet, link):
        info = P.decode_announce(packet.payload)
        if not info:
            return
        nickname, noise_public, signing_public = info
        now = self.clock()
        # The id must be the hash of the key, the signature must be made with the announced
        # signing key, and a known peer may not swap that key.
        if P.peer_id(noise_public) != packet.sender or abs(packet.timestamp / 1000 - now) > CLOCK_SKEW:
            return
        known = self.peers.get(packet.sender)
        if known and known.signing_public and known.signing_public != signing_public:
            return
        if not self._signed_by(packet, Peer(packet.sender, signing_public=signing_public)):
            return
        peer = self._peer(packet.sender)
        was_online = now - peer.last_seen < PEER_TIMEOUT
        peer.nickname = "".join(c for c in nickname if c.isprintable())[:40]
        peer.noise_public, peer.signing_public, peer.last_seen = noise_public, signing_public, now
        if packet.ttl == P.MAX_TTL and link is not None:     # heard first-hand
            peer.link = link
        if not was_online and now - self._last_announce > 2:
            self.announce()                      # so the newcomer learns about us at once

    def _on_public(self, packet):
        peer = self.peers.get(packet.sender)
        if not peer or not self._signed_by(packet, peer):
            return                               # unknown or forged sender: not shown
        text = packet.payload[:PUBLIC_TEXT_BYTES].decode("utf-8", "replace")
        peer.last_seen = self.clock()
        self._add_message(kind="public", peer="", sender=peer.id.hex(), nick=peer.name, text=text,
                          ts=packet.timestamp / 1000, mine=False, state="", id="")

    # --- private channel -------------------------------------------------------------------

    def _start_handshake(self, peer):
        peer.handshake = noise.Handshake(self.me.noise_key, initiator=True)
        peer.handshake_at = self.clock()
        peer.tries += 1
        self._send_to_peer(peer, P.NOISE_HANDSHAKE, peer.handshake.write())

    def _on_handshake(self, packet):
        peer, message = self._peer(packet.sender), packet.payload
        hs = peer.handshake
        try:
            if len(message) == 32:               # someone starts a handshake with us
                if hs and hs.initiator and self.me.id < peer.id:
                    return                       # both started at once: the lower id leads
                hs = peer.handshake = noise.Handshake(self.me.noise_key, initiator=False)
                peer.handshake_at = self.clock()
                hs.read(message)
                self._send_to_peer(peer, P.NOISE_HANDSHAKE, hs.write())
                return
            if not hs:
                return
            hs.read(message)
            if hs.initiator:
                self._send_to_peer(peer, P.NOISE_HANDSHAKE, hs.write())
        except noise.NoiseError:
            peer.handshake = None
            return
        if not hs.done:
            return
        peer.handshake = None
        # The key proven in the handshake must be the one this peer id stands for.
        if P.peer_id(hs.remote_static) != peer.id:
            return
        peer.noise_public = hs.remote_static
        peer.session = hs.session()
        peer.tries = 0
        waiting, peer.pending = peer.pending, []
        sent = set()
        for message_id, payload in waiting:
            self._send_to_peer(peer, P.NOISE_ENCRYPTED, peer.session.encrypt(payload))
            sent.add(message_id)
        for m in self.messages:
            if m["mine"] and m["id"] in sent:
                m["state"] = "sent"
                self._touch(m)

    def _on_encrypted(self, packet):
        peer = self._peer(packet.sender)
        if not peer.session:
            # They still hold a session we lost (a restart, say). Make a fresh one.
            if not peer.handshake:
                peer.tries = 0
                self._start_handshake(peer)
            return
        try:
            plain = peer.session.decrypt(packet.payload)
        except noise.NoiseError:
            return
        if not plain:
            return
        kind, body = plain[0], plain[1:]
        if kind == P.PRIVATE_MESSAGE:
            got = P.decode_private_message(body)
            if not got:
                return
            message_id, text = got
            if not any(m["id"] == message_id and m["peer"] == peer.id.hex() for m in self.messages):
                self._add_message(kind="private", peer=peer.id.hex(), sender=peer.id.hex(),
                                  nick=peer.name, text=text, ts=packet.timestamp / 1000, mine=False,
                                  state="", id=message_id)
            receipt = bytes([P.DELIVERED]) + message_id.encode()
            self._send_to_peer(peer, P.NOISE_ENCRYPTED, peer.session.encrypt(receipt))
        elif kind in (P.DELIVERED, P.READ_RECEIPT):
            message_id = body.decode("utf-8", "replace")
            for m in self.messages:
                if m["mine"] and m["id"] == message_id and m["peer"] == peer.id.hex():
                    m["state"] = "read" if kind == P.READ_RECEIPT else "delivered"
                    self._touch(m)

    # --- fragments -------------------------------------------------------------------------

    def _on_fragment(self, packet, link):
        got = P.decode_fragment(packet.payload)
        if not got:
            return
        fragment_id, index, total, original, data = got
        if total > MAX_FRAGMENTS or original == P.FRAGMENT:
            return
        key = (packet.sender, fragment_id)
        entry = self._fragments.get(key)
        if not entry:
            if len(self._fragments) >= MAX_FRAGMENT_SETS:
                self._fragments.popitem(last=False)
            entry = self._fragments[key] = {"at": self.clock(), "total": total, "parts": {}}
        if entry["total"] != total:
            return
        entry["parts"][index] = data
        if len(entry["parts"]) < total:
            return
        del self._fragments[key]
        whole = P.decode(b"".join(entry["parts"][i] for i in range(total)))
        # The pieces were relayed one by one already, so the whole is only handled here.
        if whole and whole.sender == packet.sender and whole.type == original and not self._already_seen(whole):
            self._handle(whole, link)
