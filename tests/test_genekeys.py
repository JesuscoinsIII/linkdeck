"""Gene Keys: the wheel, a profile from a birth time, matching, and the tool's routes."""
import unittest

from test_app import Base

from linkdeck.genekeys import keys, match, profile
from linkdeck.tools import genekeys as tool


class Wheel(unittest.TestCase):
    def test_tables_are_complete(self):
        self.assertEqual(sorted(keys.WHEEL), list(range(1, 65)))
        self.assertEqual(sorted(keys.NAMES), list(range(1, 65)))

    def test_published_places(self):
        # start of each key, from published wheel tables: sign start + degrees
        for key, longitude in ((41, 302.0), (25, 358.25), (17, 3.875), (2, 43.25), (1, 223.25), (60, 296.375),
                               (10, 268.25)):
            with self.subTest(key=key):
                self.assertEqual(keys.at(longitude + 0.001), (key, 1))
                self.assertEqual(keys.at(longitude + keys.KEY_SPAN - 0.001), (key, 6))
        self.assertEqual(keys.at(0.0), (25, 2))

    def test_opposites(self):
        self.assertEqual(keys.opposite(1), 2)
        self.assertEqual(keys.opposite(2), 1)
        self.assertTrue(all(keys.opposite(keys.opposite(k)) == k for k in keys.WHEEL))

    def test_near_edge(self):
        self.assertTrue(keys.near_edge(302.001))
        self.assertFalse(keys.near_edge(302.4))


class Profile(unittest.TestCase):
    def test_known_sky(self):
        # 2000-01-01 12:00 UTC: Sun 280.37, Moon 223.32, Venus 241.57, Mars 327.96, Jupiter 25.25 (any almanac)
        when = profile._time(profile.to_utc("2000-01-01", "12:00", "UTC"))
        for body, expect in (("Sun", 280.37), ("Earth", 100.37), ("Moon", 223.32), ("Venus", 241.57),
                             ("Mars", 327.96), ("Jupiter", 25.25)):
            with self.subTest(body=body):
                self.assertAlmostEqual(profile.longitude(body, when), expect, delta=0.02)

    def test_profile(self):
        p = profile.profile("2000-01-01", "12:00", "UTC")
        got = {s["id"]: (s["key"], s["line"]) for s in p["spheres"]}
        self.assertEqual(got["lifes_work"], (38, 1))          # Sun at 10°22' Capricorn
        self.assertEqual(got["evolution"], (39, 1))           # always straight across from the Life's Work
        self.assertEqual(got["pearl"], keys.at(25.25))
        self.assertEqual(keys.opposite(got["radiance"][0]), got["purpose"][0])
        self.assertEqual(len(p["spheres"]), 11)
        self.assertEqual(p["design_utc"][:7], "1999-10")

    def test_design_is_88_degrees_back(self):
        from linkdeck.vendor import astronomy
        birth = profile._time(profile.to_utc("1985-07-14", "06:30", "America/Chicago"))
        arc = astronomy.SunPosition(birth).elon - astronomy.SunPosition(profile.design_time(birth)).elon
        self.assertAlmostEqual(arc % 360, 88.0, places=4)

    def test_time_zone_counts(self):
        self.assertEqual(profile.to_utc("1985-07-14", "06:30", "America/Chicago").hour, 11)     # summer time
        self.assertEqual(profile.to_utc("1985-01-14", "06:30", "America/Chicago").hour, 12)

    def test_unknown_time_marks_the_moon(self):
        p = profile.profile("1985-07-14", zone="UTC", time_known=False)
        unsure = {s["id"]: s["unsure"] for s in p["spheres"]}
        self.assertEqual(unsure["attraction"], "key")         # the Moon crosses two keys a day
        self.assertEqual(unsure["culture"], "")               # Jupiter barely moves

    def test_bad_input(self):
        for args in (("nope", "12:00", "UTC"), ("2000-02-30", "12:00", "UTC"), ("2000-01-01", "25:00", "UTC"),
                     ("2000-01-01", "12:00", "Mars/Olympus"), ("1500-01-01", "12:00", "UTC"),
                     ("2000-01-01", "12:00", "../etc/passwd")):
            with self.subTest(args=args):
                self.assertRaises(ValueError, profile.profile, *args)


def fake(**spheres):
    """A profile with the given sphere: (key, line), everything else on keys nobody else uses."""
    spare = iter((61, 62, 63, 64, 60, 59, 58, 57, 56, 55, 54))
    return {"spheres": [{"id": s[0], "key": spheres.get(s[0], (next(spare), 1))[0],
                         "line": spheres.get(s[0], (0, 1))[1], "unsure": ""} for s in profile.SPHERES]}


class Match(unittest.TestCase):
    def test_shared_and_pair(self):
        a, b = fake(core=(34, 2), iq=(1, 3)), fake(culture=(34, 2), eq=(2, 5))
        b["spheres"] = [dict(s, key=s["key"] - 20) if s["key"] > 50 else s for s in b["spheres"]]
        found = match.links(a, b)
        kinds = {(l["kind"], l["key_a"], l["key_b"]): l for l in found}
        self.assertEqual(set(kinds), {("shared", 34, 34), ("pair", 1, 2)})
        self.assertEqual(kinds[("shared", 34, 34)]["points"], 4)        # shared 3 + same line
        self.assertEqual(kinds[("pair", 1, 2)]["points"], 2)
        self.assertEqual(match.score(found), 6)
        self.assertIn("Strength", match.describe(found[0], "Ann", "Bo"))
        titles = [p["title"] for p in match.together(a, b, "Ann", "Bo")]
        self.assertEqual(titles, ["Do together", "Build together", "Relate together", "Watch for"])

    def test_both_directions_agree(self):
        a = profile.profile("2000-01-01", "12:00", "UTC")
        b = profile.profile("1985-07-14", "06:30", "America/Chicago")
        self.assertEqual(match.score(match.links(a, b)), match.score(match.links(b, a)))


class Tool(Base):
    def add(self, **kw):
        body = {"name": "Ann", "date": "2000-01-01", "time": "12:00", "zone": "UTC"}
        body.update(kw)
        return self.c.post("/genekeys/api/people", json=body)

    def setUp(self):
        super().setUp()
        tool.store().unlink(missing_ok=True)

    def test_add_map_remove(self):
        self.assertTrue(self.add(notes="carpenter").get_json()["ok"])
        r = self.add(name="Bo", date="1985-07-14", time="", zone="America/Chicago")
        self.assertTrue(r.get_json()["ok"])
        m = self.c.get("/genekeys/api/map").get_json()
        self.assertEqual([(p["name"], p["me"]) for p in m["people"]], [("Ann", True), ("Bo", False)])
        self.assertIn("time not known", m["people"][1]["born"])
        self.assertEqual(len(m["pairs"]), 1)
        self.assertEqual(m["pairs"][0]["score"], sum(l["points"] for l in m["pairs"][0]["links"]))
        self.assertEqual(tool.store().stat().st_mode & 0o777, 0o600)
        page = self.c.get("/genekeys/")
        self.assertIn(b"carpenter", page.data)
        self.assertEqual(self.c.post("/genekeys/api/people/%s/delete" % m["people"][1]["id"]).status_code, 200)
        self.assertEqual(len(self.c.get("/genekeys/api/map").get_json()["people"]), 1)
        self.assertEqual(self.c.post("/genekeys/api/people/nobody/delete").status_code, 404)

    def test_only_one_me(self):
        self.add()
        self.add(name="Cy", me=True)
        m = self.c.get("/genekeys/api/map").get_json()
        self.assertEqual([p["name"] for p in m["people"] if p["me"]], ["Cy"])

    def test_bad_people_are_refused(self):
        for kw in ({"name": ""}, {"date": "soon"}, {"zone": "Nowhere/Land"}, {"time": "99:99"}):
            with self.subTest(kw=kw):
                self.assertEqual(self.add(**kw).status_code, 400)
        self.assertEqual(self.c.get("/genekeys/api/map").get_json()["people"], [])

    def test_names_cannot_inject_markup(self):
        self.add(name="<script>alert(1)</script>")
        self.assertNotIn(b"<script>alert(1)", self.c.get("/genekeys/").data)

    def test_ideas_need_two_people(self):
        self.add()
        self.assertEqual(self.c.post("/genekeys/api/ideas", json={"a": "x", "b": "y"}).status_code, 400)
