"""The mesh node, without a radio.  Run with:  python -m unittest discover -s tests -v

tests/vectors/ holds bitchat's own cross-platform test vectors (public domain, copied from
permissionlesstech/bitchat: docs/wire-format-test-vectors.json and
bitchatTests/Noise/NoiseTestVectors.json). Passing them is what "compatible" means here.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    from linkdeck.mesh import noise, node as N, protocol as P
except ImportError:                                  # the mesh needs `cryptography`
    raise unittest.SkipTest("cryptography is not installed")

VECTORS = Path(__file__).parent / "vectors"
WIRE = json.loads((VECTORS / "wire-format.json").read_text())
NOISE = json.loads((VECTORS / "noise.json").read_text())
h = bytes.fromhex


class WireVectors(unittest.TestCase):
    def test_frames(self):
        for v in WIRE["binaryProtocol"]["frames"]:
            with self.subTest(v["name"]):
                p = P.decode(h(v["paddedHex"]))
                self.assertIsNotNone(p)
                self.assertEqual((p.version, p.type, p.ttl, p.timestamp), (v["version"], v["type"], v["ttl"], v["timestampMillis"]))
                self.assertEqual(p.sender, h(v["senderID"]))
                self.assertEqual(p.recipient, h(v["recipientID"]) if "recipientID" in v else None)
                self.assertEqual(p.payload, h(v["payloadHex"]))
                self.assertEqual(p.signature, h(v["signatureHex"]) if "signatureHex" in v else None)
                self.assertEqual(p.route, [h(x) for x in v.get("route", [])])
                self.assertEqual(p.sync_reply, v["isRSR"])
                self.assertEqual(P.encode(p, padding=False), h(v["unpaddedHex"]))
                self.assertEqual(P.decode(h(v["unpaddedHex"])).payload, p.payload)

    def test_frames_built_here(self):
        v = WIRE["binaryProtocol"]["frames"][1]
        p = P.Packet(v["type"], h(v["senderID"]), h(v["payloadHex"]), h(v["recipientID"]),
                     v["timestampMillis"], v["ttl"], h(v["signatureHex"]))
        self.assertEqual(P.encode(p, padding=False), h(v["unpaddedHex"]))

    def test_padding(self):
        for v in WIRE["padding"]["signingBlockSizes"]:
            self.assertEqual(P._block(v["inputLength"], "classic"), v["targetLength"], v)
        for v in WIRE["padding"]["wireBlockSizes"]:
            self.assertEqual(P._block(v["inputLength"], "stride"), v["targetLength"], v)
        self.assertEqual(P.unpad(h("0102030505050505")), h("010203"))
        for size in (1, 40, 239, 240, 241, 300, 495, 496, 497, 600):
            data = bytes(range(7, 7 + size % 200)) * 4
            data = (data + b"\x00" * size)[:size]
            self.assertEqual(P.unpad(P.pad(data)) if len(P.pad(data)) > size else P.pad(data), data)

    def test_peer_id(self):
        v = WIRE["peerID"]
        self.assertEqual(P.peer_id(h(v["publicKeyHex"])).hex(), v["shortPeerID"])

    def test_announce(self):
        minimal, full = WIRE["announcementPacket"]["cases"]
        keys = h(minimal["noisePublicKey"]), h(minimal["signingPublicKey"])
        self.assertEqual(P.encode_announce("alice", *keys), h(minimal["encodedHex"]))
        for v in (minimal, full):                    # extra fields are skipped, not fatal
            self.assertEqual(P.decode_announce(h(v["encodedHex"])), ("alice",) + keys)
        self.assertTrue(h(full["encodedHex"]).startswith(
            P.encode_announce("alice", *keys, neighbours=[h(x) for x in full["directNeighbors"]])))
        self.assertIsNone(P.decode_announce(h(minimal["encodedHex"])[:-1]))

    def test_private_message(self):
        v = WIRE["privateMessagePacket"]
        self.assertEqual(P.encode_private_message(v["messageID"], v["content"]), b"\x01" + h(v["encodedHex"]))
        self.assertEqual(P.decode_private_message(h(v["encodedHex"])), (v["messageID"], v["content"]))
        for case in WIRE["noisePayload"]["cases"][:3]:
            self.assertEqual(h(case["encodedHex"])[0], case["typeByte"])
        self.assertEqual((P.PRIVATE_MESSAGE, P.READ_RECEIPT, P.DELIVERED), (1, 2, 3))

    def test_fragments(self):
        v = WIRE["fragmentation"]
        inner = P.decode(h(v["innerFrameHex"]))
        self.assertEqual(inner.payload, h(v["innerPayloadHex"]))
        pieces = P.fragment(inner, h(v["fragmentIDHex"]), limit=100, chunk=v["chunkSize"])
        self.assertEqual([p.payload.hex() for p in pieces], v["fragmentPayloadsHex"])
        self.assertTrue(all(p.type == P.FRAGMENT and p.ttl == v["ttl"] for p in pieces))
        parts = [P.decode_fragment(p.payload) for p in pieces]
        self.assertEqual(b"".join(part[4] for part in parts), h(v["innerFrameHex"]))
        self.assertEqual({part[3] for part in parts}, {v["originalType"]})

    def test_signatures_and_relay(self):
        seed = Ed25519PrivateKey.from_private_bytes(h(WIRE["inputs"]["signingSeed"]))
        for v in WIRE["wirePayloadInterop"]["cases"]:
            with self.subTest(v["name"]):
                p = P.decode(h(v["wireFrameHex"]))
                self.assertEqual(p.payload.decode(), v["payloadUTF8"])
                self.assertEqual(bool(p.wire), v["isCompressedOnWire"])
                inputs = P.signing_inputs(p)
                self.assertIn(h(v["signingPreimageHex"]), inputs)
                seed.public_key().verify(p.signature, h(v["signingPreimageHex"]))
                # a packet that is passed on keeps the sender's bytes
                p.ttl, p.sync_reply = v["relayTTL"], v["relayIsRSR"]
                self.assertEqual(P.encode(p, padding=False), h(v["relayedWireFrameHex"]))
                if not v["relayIsRSR"]:
                    self.assertEqual(P.with_ttl(h(v["wireFrameHex"]), v["relayTTL"]), h(v["relayedWireFrameHex"]))

    def test_compression_round_trip(self):
        text = ("the mesh is up near the north gate. " * 8).encode()
        p = P.Packet(P.MESSAGE, b"\x01" * 8, text, P.BROADCAST, 5)
        frame = P.encode(p)
        self.assertLess(len(frame), len(text) + 30)
        self.assertEqual(P.decode(frame).payload, text)
        self.assertIsNone(P.inflate(P.deflate(text), len(text) - 1))      # wrong declared size

    def test_garbage_is_refused(self):
        good = P.encode(P.Packet(P.MESSAGE, b"\x01" * 8, b"hi", P.BROADCAST, 5), padding=False)
        for bad in (b"", b"\x01", good[:-1], good + b"\x00\x00", b"\x09" + good[1:], bytes(300), os.urandom(64)):
            self.assertIsNone(P.decode(bad))


class NoiseVectors(unittest.TestCase):
    def test_handshake_vectors(self):
        for v in NOISE:
            key = lambda name: X25519PrivateKey.from_private_bytes(h(v[name]))  # noqa: E731
            a = noise.Handshake(key("init_static"), True, h(v["init_prologue"]), key("init_ephemeral"))
            b = noise.Handshake(key("resp_static"), False, h(v["resp_prologue"]), key("resp_ephemeral"))
            for i, m in enumerate(v["messages"][:3]):
                writer, reader = (a, b) if i % 2 == 0 else (b, a)
                wire = writer.write(h(m["payload"]))
                self.assertEqual(wire.hex(), m["ciphertext"])
                self.assertEqual(reader.read(wire), h(m["payload"]))
            self.assertTrue(a.done and b.done)
            self.assertEqual(a.hash, b.hash)
            if "handshake_hash" in v:
                self.assertEqual(a.hash.hex(), v["handshake_hash"])
            self.assertEqual(a.remote_static, noise.public_bytes(key("resp_static")))
            self.assertEqual(b.remote_static, noise.public_bytes(key("init_static")))
            # Transport messages: the vectors are plain Noise, bitchat puts the counter in front.
            sa, sb = a.session(), b.session()
            counters = {id(sa): 0, id(sb): 0}
            for i, m in enumerate(v["messages"][3:]):
                sender, receiver = (sb, sa) if i % 2 == 0 else (sa, sb)
                out = sender.encrypt(h(m["payload"]))
                self.assertEqual(out[:4], counters[id(sender)].to_bytes(4, "big"))
                self.assertEqual(out[4:].hex(), m["ciphertext"])
                self.assertEqual(receiver.decrypt(out), h(m["payload"]))
                counters[id(sender)] += 1

    def test_session_rules(self):
        a = noise.Handshake(X25519PrivateKey.generate(), True)
        b = noise.Handshake(X25519PrivateKey.generate(), False)
        m1 = a.write()
        b.read(m1)
        m2 = b.write()
        a.read(m2)
        m3 = a.write()
        b.read(m3)
        self.assertEqual((len(m1), len(m2), len(m3)), noise.MESSAGE_LENGTHS)
        sa, sb = a.session(), b.session()
        one, two, three = sa.encrypt(b"1"), sa.encrypt(b"2"), sa.encrypt(b"3")
        self.assertEqual(sb.decrypt(three), b"3")                 # out of order is fine
        self.assertEqual(sb.decrypt(one), b"1")
        with self.assertRaises(noise.NoiseError):                # a replay is not
            sb.decrypt(one)
        with self.assertRaises(noise.NoiseError):
            sb.decrypt(two[:-1] + bytes([two[-1] ^ 1]))
        self.assertEqual(sb.decrypt(two), b"2")
        with self.assertRaises(noise.NoiseError):                # wrong direction
            sa.decrypt(sa.encrypt(b"x"))

    def test_bad_handshake_input(self):
        b = noise.Handshake(X25519PrivateKey.generate(), False)
        with self.assertRaises(noise.NoiseError):
            b.read(b"short")
        b = noise.Handshake(X25519PrivateKey.generate(), False)
        b.read(bytes(32))                                        # an all-zero key
        with self.assertRaises(noise.NoiseError):
            b.write()


class Air:
    """Wires nodes together. Frames queue here and move when the test calls run()."""

    def __init__(self):
        self.queue, self.nodes, self.edges, self.now = [], {}, set(), 1_800_000_000.0
        self.sent = 0

    def add(self, name, nickname=None):
        node = N.Node(N.Identity(), nickname or name, clock=lambda: self.now)
        node.transport = _Plug(self, name)
        self.nodes[name] = node
        return node

    def connect(self, a, b):
        self.edges.add(frozenset((a, b)))
        self.nodes[a].link_up(b)
        self.nodes[b].link_up(a)
        self.run()

    def cut(self, a, b):
        self.edges.discard(frozenset((a, b)))
        self.nodes[a].link_down(b)
        self.nodes[b].link_down(a)

    def run(self, drop=None):
        for _ in range(10_000):
            if not self.queue:
                return
            src, dst, frame = self.queue.pop(0)
            if frozenset((src, dst)) in self.edges and not (drop and drop(src, dst, frame)):
                self.nodes[dst].receive(frame, link=src)
        raise AssertionError("frames never stopped circulating")


class _Plug:
    def __init__(self, air, name):
        self.air, self.name, self.limit = air, name, P.MAX_FRAME

    def frame_limit(self):
        return self.limit

    def send(self, frame, to=None, exclude=None):
        for edge in self.air.edges:
            if self.name in edge:
                (other,) = edge - {self.name}
                if other != exclude and to in (None, other):
                    self.air.sent += 1
                    self.air.queue.append((self.name, other, frame))


def texts(node, kind="public"):
    return [(m["nick"], m["text"]) for m in node.messages if m["kind"] == kind and not m["mine"]]


class Mesh(unittest.TestCase):
    def setUp(self):
        self.air = Air()

    def line(self, *names):
        nodes = [self.air.add(n) for n in names]
        for a, b in zip(names, names[1:]):
            self.air.connect(a, b)
        for node in nodes:                                    # one more round so all know all
            node.announce()
        self.air.run()
        return nodes

    def test_neighbours_find_each_other(self):
        a, b = self.line("ann", "bob")
        snap = a.snapshot()
        self.assertEqual([(p["nick"], p["online"], p["direct"]) for p in snap["peers"]], [("bob", True, True)])
        self.assertEqual(snap["me"]["id"], a.me.id.hex())
        self.assertEqual(len(snap["me"]["fingerprint"]), 64)

    def test_public_message_crosses_the_mesh(self):
        a, b, c, d = self.line("ann", "bob", "cy", "dee")
        ok, _ = a.send_public("  hello mesh ")
        self.assertTrue(ok)
        self.air.run()
        for node in (b, c, d):
            self.assertEqual(texts(node), [("ann", "hello mesh")])
        self.assertEqual(texts(a), [])
        far = [p for p in d.snapshot()["peers"] if p["nick"] == "ann"][0]
        self.assertTrue(far["online"] and not far["direct"])

    def test_no_echo_in_a_ring(self):
        a, b, c = self.line("ann", "bob", "cy")
        self.air.connect("cy", "ann")
        self.air.sent = 0
        a.send_public("once")
        self.air.run()                                         # would raise if it looped
        self.assertEqual(texts(b), [("ann", "once")])
        self.assertEqual(texts(c), [("ann", "once")])
        self.assertLessEqual(self.air.sent, 6)

    def test_ttl_limits_reach(self):
        names = ["n%d" % i for i in range(10)]
        nodes = self.line(*names)
        nodes[0].send_public("far")
        self.air.run()
        got = [bool(texts(n)) for n in nodes[1:]]
        self.assertEqual(got, [True] * 7 + [False] * 2)        # TTL 7: seven hops

    def test_long_public_message_is_fragmented(self):
        a, b, c = self.line("ann", "bob", "cy")
        text = " ".join(os.urandom(4).hex() for _ in range(200))       # does not compress below a frame
        frames = []
        a.send_public(text)
        self.air.run(drop=lambda s, d, f: frames.append(len(f)) and False)
        self.assertTrue(all(n <= P.MAX_FRAME for n in frames))
        self.assertGreater(len(frames), 4)
        self.assertEqual(texts(c), [("ann", text)])

    def test_small_links_get_small_frames(self):
        a, b = self.line("ann", "bob")
        a.transport.limit = 182                                 # an MTU of 185
        frames = []
        a.send_public("x" * 50 + os.urandom(150).hex())
        self.air.run(drop=lambda s, d, f: frames.append(len(f)) and False)
        self.assertTrue(frames and all(n <= 182 for n in frames), frames)
        self.assertEqual(len(texts(b)), 1)

    def test_forged_public_message_is_not_shown(self):
        a, b = self.line("ann", "bob")
        eve = Ed25519PrivateKey.generate()
        p = P.Packet(P.MESSAGE, a.me.id, b"i am ann", P.BROADCAST, int(self.air.now * 1000))
        p.signature = eve.sign(P.signing_inputs(p)[0])
        b.receive(P.encode(p), link="ann")
        p2 = P.Packet(P.MESSAGE, a.me.id, b"unsigned", P.BROADCAST, int(self.air.now * 1000))
        b.receive(P.encode(p2), link="ann")
        stranger = P.Packet(P.MESSAGE, os.urandom(8), b"who", P.BROADCAST, int(self.air.now * 1000))
        b.receive(P.encode(stranger), link="ann")
        self.assertEqual(texts(b), [])

    def test_announce_must_match_its_keys(self):
        a, b = self.line("ann", "bob")
        eve = N.Identity()
        # claims ann's id with other keys
        fake = P.Packet(P.ANNOUNCE, a.me.id, P.encode_announce("ann2", eve.noise_public, eve.signing_public),
                        None, int(self.air.now * 1000))
        fake.signature = eve.signing_key.sign(P.signing_inputs(fake)[0])
        b.receive(P.encode(fake), link="x")
        # own id, but tries to replace ann's signing key later: also own noise key reused
        swap = P.Packet(P.ANNOUNCE, a.me.id, P.encode_announce("ann3", a.me.noise_public, eve.signing_public),
                        None, int(self.air.now * 1000) + 1)
        swap.signature = eve.signing_key.sign(P.signing_inputs(swap)[0])
        b.receive(P.encode(swap), link="x")
        # a stale one
        old = P.Packet(P.ANNOUNCE, eve.id, P.encode_announce("eve", eve.noise_public, eve.signing_public),
                       None, int((self.air.now - 3600) * 1000))
        old.signature = eve.signing_key.sign(P.signing_inputs(old)[0])
        b.receive(P.encode(old), link="x")
        self.assertEqual([p["nick"] for p in b.snapshot()["peers"]], ["ann"])

    def test_private_message_and_receipt(self):
        a, b, c = self.line("ann", "bob", "cy")
        seen_by_bob = []
        ok, note = a.send_private(c.me.id.hex(), "for cy only")
        self.assertTrue(ok, note)
        self.air.run(drop=lambda s, d, f: d == "bob" and seen_by_bob.append(f) and False)
        self.assertEqual(texts(c, "private"), [("ann", "for cy only")])
        self.assertEqual(texts(b, "private"), [])
        self.assertFalse(any(b"for cy only" in f for f in seen_by_bob))
        self.assertEqual([m["state"] for m in a.messages if m["mine"]], ["delivered"])
        self.assertTrue([p for p in a.snapshot()["peers"] if p["nick"] == "cy"][0]["secure"])
        # the session is reused, both ways
        c.send_private(a.me.id.hex(), "got it")
        a.send_private(c.me.id.hex(), "second")
        self.air.run()
        self.assertEqual(texts(a, "private"), [("cy", "got it")])
        self.assertEqual(texts(c, "private"), [("ann", "for cy only"), ("ann", "second")])

    def test_both_start_a_private_chat_at_once(self):
        a, b = self.line("ann", "bob")
        a.send_private(b.me.id.hex(), "from ann")
        b.send_private(a.me.id.hex(), "from bob")
        self.air.run()
        self.assertEqual(texts(a, "private"), [("bob", "from bob")])
        self.assertEqual(texts(b, "private"), [("ann", "from ann")])

    def test_private_chat_recovers_after_a_restart(self):
        a, b = self.line("ann", "bob")
        a.send_private(b.me.id.hex(), "one")
        self.air.run()
        b.peers[a.me.id].session = None                         # bob restarted and lost the session
        a.send_private(b.me.id.hex(), "lost")
        self.air.run()
        a.send_private(b.me.id.hex(), "two")
        self.air.run()
        self.assertEqual(texts(b, "private"), [("ann", "one"), ("ann", "two")])

    def test_private_message_gives_up_when_nobody_answers(self):
        a, b = self.line("ann", "bob")
        self.air.cut("ann", "bob")
        a.send_private(b.me.id.hex(), "anyone?")
        for _ in range(N.HANDSHAKE_TRIES + 1):
            self.air.now += N.HANDSHAKE_TIMEOUT + 1
            a.tick()
        self.assertEqual([m["state"] for m in a.messages if m["mine"]], ["failed"])

    def test_impostor_cannot_finish_a_handshake(self):
        a, b = self.line("ann", "bob")
        eve = N.Identity()
        hs = noise.Handshake(eve.noise_key, True)

        def send(payload):
            p = P.Packet(P.NOISE_HANDSHAKE, a.me.id, payload, b.me.id, int(self.air.now * 1000) + len(payload))
            b.receive(P.encode(p), link="ann")

        replies = []
        self.air.edges.clear()
        b.transport.send = lambda frame, to=None, exclude=None: replies.append(P.decode(frame))
        send(hs.write())
        hs.read([r for r in replies if r.type == P.NOISE_HANDSHAKE][-1].payload)
        send(hs.write())
        self.assertIsNone(b.peers[a.me.id].session)             # eve's key is not ann's id

    def test_limits(self):
        a, b = self.line("ann", "bob")
        self.assertFalse(a.send_public("   ")[0])
        self.assertFalse(a.send_public("x" * (N.PUBLIC_TEXT_BYTES + 1))[0])
        self.assertFalse(a.send_private(b.me.id.hex(), "é" * 128)[0])
        self.assertFalse(a.send_private("zz", "hi")[0])
        self.assertFalse(a.send_private("00" * 8, "hi")[0])

    def test_leave_and_timeout(self):
        a, b, c = self.line("ann", "bob", "cy")
        c.leave()
        self.air.run()
        self.assertEqual([p["nick"] for p in a.snapshot()["peers"]], ["bob"])
        self.air.now += N.PEER_TIMEOUT + 1
        self.assertEqual(a.snapshot()["peers"], [])

    def test_snapshot_since(self):
        a, b = self.line("ann", "bob")
        b.send_public("one")
        self.air.run()
        first = a.snapshot()
        b.send_public("two")
        self.air.run()
        self.assertEqual([m["text"] for m in a.snapshot(first["seq"])["messages"]], ["two"])

    def test_identity_is_kept(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "mesh", "identity.json")
            one, two = N.Identity.load(path), N.Identity.load(path)
            self.assertEqual(one.id, two.id)
            self.assertEqual(one.signing_public, two.signing_public)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)


class Page(unittest.TestCase):
    """The web side, with a pretend radio that joins two LinkDecks."""

    def setUp(self):
        import test_app                                         # sets up the throwaway home
        from linkdeck import create_app
        self.air = Air()
        self.apps = []
        for name in ("ann", "bob"):
            app = create_app({"mesh_nickname": name, "owner": ""})
            client = app.test_client()
            client.post("/login", data={"password": "test-password"})
            self.apps.append((app, client, name))

    def radio(self, app, name):
        air = self.air

        class Fake(_Plug):
            running, error = False, ""

            def __init__(self, node, log):
                super().__init__(air, name)
                air.nodes[name] = node

            def start(self):
                self.running = True
                return True

            def stop(self):
                self.running = False

            def status(self):
                return {"running": self.running, "error": "", "links": 1}

        from linkdeck.tools import mesh
        with app.app_context():
            mesh.service().make_transport = Fake

    def test_needs_login(self):
        app, client, _ = self.apps[0]
        fresh = app.test_client()
        self.assertEqual(fresh.get("/mesh/api/state").status_code, 401)
        self.assertEqual(fresh.post("/mesh/send", json={"text": "x"}).status_code, 401)
        self.assertEqual(fresh.post("/mesh/start").status_code, 401)

    def test_off_by_default(self):
        app, client, _ = self.apps[0]
        self.assertEqual(client.get("/mesh/").status_code, 200)
        state = client.get("/mesh/api/state").get_json()
        self.assertFalse(state["running"])
        r = client.post("/mesh/send", json={"text": "hello"}).get_json()
        self.assertFalse(r["ok"])
        self.assertIn("off", r["output"])
        self.assertTrue(client.post("/mesh/stop").get_json()["ok"])

    def test_two_linkdecks_talk(self):
        (app_a, a, _), (app_b, b, _) = self.apps
        self.radio(app_a, "ann")
        self.radio(app_b, "bob")
        home = os.environ["XDG_DATA_HOME"]
        try:
            for client, name in ((a, "ann"), (b, "bob")):       # two computers: two sets of keys
                os.environ["XDG_DATA_HOME"] = tempfile.mkdtemp(dir=home, prefix=name)
                self.assertTrue(client.post("/mesh/start").get_json()["ok"])
        finally:
            os.environ["XDG_DATA_HOME"] = home
        self.air.connect("ann", "bob")
        self.assertTrue(a.post("/mesh/send", json={"text": "hi bob"}).get_json()["ok"])
        self.air.run()
        state = b.get("/mesh/api/state").get_json()
        self.assertTrue(state["running"])
        self.assertEqual([(m["nick"], m["text"], m["kind"]) for m in state["messages"]], [("ann", "hi bob", "public")])
        ann = state["peers"][0]
        self.assertEqual((ann["nick"], ann["online"]), ("ann", True))
        self.assertTrue(b.post("/mesh/send", json={"text": "psst", "to": ann["id"]}).get_json()["ok"])
        self.air.run()
        got = a.get("/mesh/api/state?since=%d" % 0).get_json()["messages"]
        self.assertEqual([(m["text"], m["kind"]) for m in got if not m["mine"]], [("psst", "private")])
        sent = [m for m in b.get("/mesh/api/state").get_json()["messages"] if m["mine"]]
        self.assertEqual(sent[0]["state"], "delivered")
        self.assertFalse(b.post("/mesh/send", json={"text": "x", "to": "nobody"}).get_json()["ok"])
        self.assertTrue(b.post("/mesh/stop").get_json()["ok"])
        self.assertFalse(b.get("/mesh/api/state").get_json()["running"])


if __name__ == "__main__":
    unittest.main()
