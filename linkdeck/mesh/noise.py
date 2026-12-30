"""Noise_XX_25519_ChaChaPoly_SHA256, as bitchat uses it for private messages.

Three handshake messages (-> e   <- e, ee, s, es   -> s, se), which bitchat sends with
empty payloads and an empty prologue; both sides learn the other's long-term key and get one cipher per
direction. See https://noiseprotocol.org/noise.html.

One difference from plain Noise after the handshake: bitchat sends the message counter as
four bytes in front of each ciphertext, because packets on a mesh can be lost or arrive
out of order.
"""
import hashlib
import hmac
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

NAME = b"Noise_XX_25519_ChaChaPoly_SHA256"        # exactly 32 bytes, so it is the first hash
MESSAGE_LENGTHS = (32, 96, 64)                    # with empty payloads
REPLAY_WINDOW = 1024


class NoiseError(Exception):
    pass


def public_bytes(private_key):
    return private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def _dh(private_key, public_raw):
    try:
        return private_key.exchange(X25519PublicKey.from_public_bytes(public_raw))
    except Exception as e:       # wrong length, or a point that gives an all-zero secret
        raise NoiseError("bad public key") from e


def _hkdf(chaining_key, material):
    temp = hmac.new(chaining_key, material, hashlib.sha256).digest()
    one = hmac.new(temp, b"\x01", hashlib.sha256).digest()
    two = hmac.new(temp, one + b"\x02", hashlib.sha256).digest()
    return one, two


def _nonce(n):
    return b"\x00\x00\x00\x00" + struct.pack("<Q", n)


class _State:
    """Noise's SymmetricState: the running hash, the chaining key and the handshake cipher."""

    def __init__(self, prologue):
        self.h = NAME
        self.ck = NAME
        self.k = None
        self.n = 0
        self.mix_hash(prologue)

    def mix_hash(self, data):
        self.h = hashlib.sha256(self.h + data).digest()

    def mix_key(self, material):
        self.ck, self.k = _hkdf(self.ck, material)
        self.n = 0

    def seal(self, plaintext):
        if self.k is None:
            out = plaintext
        else:
            out = ChaCha20Poly1305(self.k).encrypt(_nonce(self.n), plaintext, self.h)
            self.n += 1
        self.mix_hash(out)
        return out

    def open(self, ciphertext):
        if self.k is None:
            out = ciphertext
        else:
            try:
                out = ChaCha20Poly1305(self.k).decrypt(_nonce(self.n), ciphertext, self.h)
            except InvalidTag as e:
                raise NoiseError("handshake message does not decrypt") from e
            self.n += 1
        self.mix_hash(ciphertext)
        return out


class Handshake:
    """One side of an XX handshake. The initiator calls write, read, write; the responder
    read, write, read. Afterwards `remote_static` is the other side's long-term key and
    session() gives the ciphers."""

    def __init__(self, static_key, initiator, prologue=b"", ephemeral=None):
        self.s = static_key
        self.initiator = initiator
        self.e = ephemeral       # only given by tests; normally made fresh in write()
        self.remote_e = None
        self.remote_static = None
        self.step = 0
        self._st = _State(prologue)

    @property
    def done(self):
        return self.step == 3

    def _my_turn(self):
        return (self.step % 2 == 0) == self.initiator

    def write(self, payload=b""):
        if self.done or not self._my_turn():
            raise NoiseError("not this side's turn to write")
        st, out = self._st, b""
        if self.step in (0, 1):                          # e
            self.e = self.e or X25519PrivateKey.generate()
            out += public_bytes(self.e)
            st.mix_hash(out)
        if self.step == 1:                               # ee, s, es
            st.mix_key(_dh(self.e, self.remote_e))
            out += st.seal(public_bytes(self.s))
            st.mix_key(_dh(self.s, self.remote_e))
        if self.step == 2:                               # s, se
            out += st.seal(public_bytes(self.s))
            st.mix_key(_dh(self.s, self.remote_e))
        out += st.seal(payload)
        self.step += 1
        return out

    def read(self, message):
        if self.done or self._my_turn():
            raise NoiseError("not this side's turn to read")
        if len(message) < MESSAGE_LENGTHS[self.step]:
            raise NoiseError("handshake message is too short")
        st, at = self._st, 0
        if self.step in (0, 1):                          # e
            self.remote_e, at = message[:32], 32
            st.mix_hash(self.remote_e)
        if self.step == 1:                               # ee, s, es
            st.mix_key(_dh(self.e, self.remote_e))
            self.remote_static, at = st.open(message[at:at + 48]), at + 48
            st.mix_key(_dh(self.e, self.remote_static))
        if self.step == 2:                               # s, se
            self.remote_static, at = st.open(message[at:at + 48]), at + 48
            st.mix_key(_dh(self.e, self.remote_static))
        payload = st.open(message[at:])
        self.step += 1
        return payload

    @property
    def hash(self):
        return self._st.h

    def session(self):
        if not self.done:
            raise NoiseError("handshake is not finished")
        first, second = _hkdf(self._st.ck, b"")
        send, receive = (first, second) if self.initiator else (second, first)
        return Session(send, receive)


class Session:
    """The two transport ciphers. Each message is counter(4) + ciphertext + tag(16)."""

    def __init__(self, send_key, receive_key):
        self._send = ChaCha20Poly1305(send_key)
        self._receive = ChaCha20Poly1305(receive_key)
        self._n = 0
        self._highest = -1
        self._seen = set()

    def encrypt(self, plaintext):
        if self._n >= 0xFFFFFFFF:
            raise NoiseError("session is used up; start a new one")
        n, self._n = self._n, self._n + 1
        return struct.pack(">I", n) + self._send.encrypt(_nonce(n), plaintext, b"")

    def decrypt(self, data):
        if len(data) < 4 + 16:
            raise NoiseError("message too short")
        (n,) = struct.unpack_from(">I", data)
        if n in self._seen or n <= self._highest - REPLAY_WINDOW:
            raise NoiseError("message was already received")
        try:
            plaintext = self._receive.decrypt(_nonce(n), data[4:], b"")
        except InvalidTag as e:
            raise NoiseError("message does not decrypt") from e
        self._seen.add(n)
        if n > self._highest:
            self._highest = n
            self._seen = {x for x in self._seen if x > n - REPLAY_WINDOW}
        return plaintext
