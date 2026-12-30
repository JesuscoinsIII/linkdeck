"""bitchat packets on the wire.

    header   version(1) type(1) ttl(1) timestamp(8, ms) flags(1) payload-length(2; 4 in v2)
    then     sender(8) [recipient(8)] [route: count(1) + 8 each, v2 only] payload [signature(64)]

All numbers are big-endian. A frame is padded PKCS#7-style up to 256/512/1024/2048 bytes so
its length says little about its content. Follows the reference clients
(permissionlesstech/bitchat and bitchat-android) as of December 2026.
"""
import hashlib
import struct
import zlib
from dataclasses import dataclass, field

SERVICE_UUID = "f47b5e2d-4a9e-4c5a-9b3f-8e1d2c3a4b5c"
CHARACTERISTIC_UUID = "a1b2c3d4-e5f6-4a5b-8c9d-0e1f2a3b4c5d"

ANNOUNCE, MESSAGE, LEAVE = 0x01, 0x02, 0x03
NOISE_HANDSHAKE, NOISE_ENCRYPTED = 0x10, 0x11
FRAGMENT = 0x20

# First byte of a decrypted private payload.
PRIVATE_MESSAGE, READ_RECEIPT, DELIVERED = 0x01, 0x02, 0x03

HAS_RECIPIENT, HAS_SIGNATURE, IS_COMPRESSED, HAS_ROUTE, IS_SYNC_REPLY = 0x01, 0x02, 0x04, 0x08, 0x10

BROADCAST = b"\xff" * 8
MAX_TTL = 7
MAX_PAYLOAD = 64 * 1024          # far above anything text needs; larger frames are dropped
MAX_FRAME = 512                  # one Bluetooth write; longer packets are split into fragments
FRAGMENT_HEADER = 13
COMPRESS_FROM = 100              # bytes


@dataclass
class Packet:
    type: int
    sender: bytes
    payload: bytes
    recipient: bytes | None = None
    timestamp: int = 0           # milliseconds since 1970
    ttl: int = MAX_TTL
    signature: bytes | None = None
    version: int = 1
    route: list = field(default_factory=list)
    sync_reply: bool = False
    # How the payload travelled, for packets that were received: b"" = as is, bytes = these
    # compressed bytes. None = a packet made here. A signature covers the bytes as sent, so
    # checking one must not compress again (two zlib builds can differ).
    wire: bytes | None = None

    @property
    def is_broadcast(self):
        return self.recipient is None or self.recipient == BROADCAST


def peer_id(noise_public_key):
    """A peer's 8-byte id is the start of the SHA-256 of its encryption key."""
    return hashlib.sha256(noise_public_key).digest()[:8]


# --- padding -------------------------------------------------------------------------------

def _block(size, rule):
    if rule == "stride":         # newer iOS on the wire
        return next((b for b in range(256, 2049, 256) if size <= b), size)
    return next((b for b in (256, 512, 1024, 2048) if size + 16 <= b), size)


def pad(data, rule="classic"):
    need = _block(len(data), rule) - len(data)
    return data + bytes([need]) * need if 0 < need <= 255 else data


def unpad(data):
    if not data:
        return data
    n = data[-1]
    if 0 < n <= len(data) and data.endswith(bytes([n]) * n):
        return data[:-n]
    return data


# --- compression ---------------------------------------------------------------------------

def should_compress(data):
    """Skip short payloads and ones that look random (keys, ciphertext)."""
    if len(data) < COMPRESS_FROM:
        return False
    return len(set(data)) / min(len(data), 256) < 0.9


def deflate(data):
    c = zlib.compressobj(zlib.Z_DEFAULT_COMPRESSION, zlib.DEFLATED, -15)   # raw, no header
    out = c.compress(data) + c.flush()
    return out if 0 < len(out) < len(data) else None


def inflate(data, size):
    try:
        d = zlib.decompressobj(-15)
        out = d.decompress(data, size + 1)
    except zlib.error:
        return None
    return out if len(out) == size and not d.unconsumed_tail else None


# --- packets -------------------------------------------------------------------------------

def encode(p, padding=True, for_signing=False):
    """Packet -> bytes. for_signing gives the bytes a signature covers: no signature and
    TTL 0, because the TTL changes at every hop."""
    if p.version not in (1, 2) or len(p.sender) != 8:
        return None
    if p.recipient is not None and len(p.recipient) != 8:
        return None
    route = p.route if p.version == 2 else []
    if len(route) > 255 or any(len(hop) != 8 for hop in route):
        return None
    lenfmt = ">I" if p.version == 2 else ">H"

    body, compressed = p.payload, False
    if p.wire:
        body, compressed = p.wire, True
    elif p.wire is None and should_compress(p.payload):
        small = deflate(p.payload)
        if small:
            body, compressed = small, True
    if compressed:
        body = struct.pack(lenfmt, len(p.payload)) + body
    if len(body) > (0xFFFFFFFF if p.version == 2 else 0xFFFF):
        return None

    signature = None if for_signing else p.signature
    flags = ((HAS_RECIPIENT if p.recipient is not None else 0) | (HAS_SIGNATURE if signature else 0)
             | (IS_COMPRESSED if compressed else 0) | (HAS_ROUTE if route else 0)
             | (IS_SYNC_REPLY if p.sync_reply and not for_signing else 0))
    out = bytearray(struct.pack(">BBBQB", p.version, p.type, 0 if for_signing else p.ttl,
                                p.timestamp, flags))
    out += struct.pack(lenfmt, len(body))
    out += p.sender
    if p.recipient is not None:
        out += p.recipient
    if route:
        out += bytes([len(route)]) + b"".join(route)
    out += body
    if signature:
        if len(signature) != 64:
            return None
        out += signature
    return pad(bytes(out)) if padding else bytes(out)


def _decode(data):
    if len(data) < 22 or data[0] not in (1, 2):
        return None
    version, ptype, ttl, timestamp, flags = struct.unpack_from(">BBBQB", data)
    if version == 2:
        (length,), at, lenfmt = struct.unpack_from(">I", data, 12), 16, ">I"
    else:
        (length,), at, lenfmt = struct.unpack_from(">H", data, 12), 14, ">H"
    if length > MAX_PAYLOAD:
        return None
    if at + 8 > len(data):
        return None
    sender, at = data[at:at + 8], at + 8
    recipient = None
    if flags & HAS_RECIPIENT:
        if at + 8 > len(data):
            return None
        recipient, at = data[at:at + 8], at + 8
    route = []
    if version == 2 and flags & HAS_ROUTE:
        if at >= len(data):
            return None
        count, at = data[at], at + 1
        if at + count * 8 > len(data):
            return None
        route = [data[at + i * 8:at + i * 8 + 8] for i in range(count)]
        at += count * 8
    if at + length > len(data):
        return None
    body, at = data[at:at + length], at + length
    wire = b""
    if flags & IS_COMPRESSED:
        prefix = struct.calcsize(lenfmt)
        if len(body) <= prefix:
            return None
        (size,) = struct.unpack_from(lenfmt, body)
        if size > MAX_PAYLOAD:
            return None
        wire = body[prefix:]
        body = inflate(wire, size)
        if body is None:
            return None
    signature = None
    if flags & HAS_SIGNATURE:
        if at + 64 > len(data):
            return None
        signature, at = data[at:at + 64], at + 64
    if at != len(data):
        return None
    return Packet(ptype, sender, body, recipient, timestamp, ttl, signature, version, route,
                  bool(flags & IS_SYNC_REPLY), wire)


def decode(data):
    """bytes -> Packet, or None for anything malformed. Tried as is, then without padding."""
    data = bytes(data)
    return _decode(data) or (_decode(unpad(data)) if unpad(data) is not data else None)


def signing_inputs(p):
    """The byte strings a valid signature of this packet may cover. Clients sign the padded
    frame, and two padding rules are in use."""
    raw = encode(p, padding=False, for_signing=True)
    if raw is None:
        return []
    out = []
    for candidate in (pad(raw), pad(raw, "stride")):
        if candidate not in out:
            out.append(candidate)
    return out


def with_ttl(frame, ttl):
    """The same frame with another TTL: how a packet is passed on without touching the
    signed bytes."""
    return frame[:2] + bytes([ttl]) + frame[3:]


# --- small type-length-value payloads ------------------------------------------------------

def _tlv(pairs):
    out = bytearray()
    for kind, value in pairs:
        if len(value) > 255:
            raise ValueError("value too long for a one-byte length")
        out += bytes([kind, len(value)]) + value
    return bytes(out)


def _read_tlv(data):
    at, out = 0, []
    while at + 2 <= len(data):
        kind, length = data[at], data[at + 1]
        at += 2
        if at + length > len(data):
            return None
        out.append((kind, data[at:at + length]))
        at += length
    return out


def encode_announce(nickname, noise_key, signing_key, neighbours=()):
    pairs = [(1, nickname.encode()[:255]), (2, noise_key), (3, signing_key)]
    if neighbours:
        pairs.append((4, b"".join(list(neighbours)[:10])))
    return _tlv(pairs)


def decode_announce(data):
    """-> (nickname, noise key, signing key) or None. Unknown fields are skipped."""
    fields = _read_tlv(data)
    if fields is None:
        return None
    got = dict((k, v) for k, v in fields if k in (1, 2, 3))
    if len(got) != 3 or len(got[2]) != 32 or len(got[3]) != 32:
        return None
    return got[1].decode("utf-8", "replace"), got[2], got[3]


def encode_private_message(message_id, text):
    """Inside the encryption: type byte, then id and text. Text is limited to 255 bytes,
    the size every bitchat client accepts."""
    return bytes([PRIVATE_MESSAGE]) + _tlv([(0, message_id.encode()), (1, text.encode())])


def decode_private_message(data):
    """-> (message id, text) or None. `data` is the payload after the type byte."""
    at, message_id, text = 0, None, None
    while at + 2 <= len(data):
        kind = data[at]
        if kind in (0, 1):
            length, at = data[at + 1], at + 2
        elif kind == 2 and at + 3 <= len(data):          # long text (two-byte length)
            length, at = struct.unpack_from(">H", data, at + 1)[0], at + 3
        else:
            return None
        if at + length > len(data):
            return None
        value, at = data[at:at + length].decode("utf-8", "replace"), at + length
        if kind == 0:
            message_id = value
        else:
            text = value
    return (message_id, text) if message_id and text is not None else None


# --- fragments -----------------------------------------------------------------------------

def fragment(p, fragment_id, limit=MAX_FRAME, chunk=None):
    """Split a packet whose frame is longer than `limit` into FRAGMENT packets that each fit.
    Returns [p] when it fits already."""
    full = encode(p, padding=False)
    if full is None:
        return []
    if len(full) <= limit:
        return [p]
    overhead = 14 + 8 + (8 if p.recipient is not None else 0) + FRAGMENT_HEADER + 16
    chunk = chunk or max(32, min(469, limit - overhead))
    pieces = [full[i:i + chunk] for i in range(0, len(full), chunk)]
    if len(pieces) > 0xFFFF:
        return []
    return [Packet(FRAGMENT, p.sender,
                   fragment_id + struct.pack(">HHB", i, len(pieces), p.type) + piece,
                   p.recipient, p.timestamp, p.ttl)
            for i, piece in enumerate(pieces)]


def decode_fragment(payload):
    """-> (id, index, total, original type, data) or None."""
    if len(payload) <= FRAGMENT_HEADER:
        return None
    index, total, original = struct.unpack_from(">HHB", payload, 8)
    if total == 0 or index >= total:
        return None
    return payload[:8], index, total, original, payload[FRAGMENT_HEADER:]
